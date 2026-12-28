# SPDX-License-Identifier: GPL-3.0-or-later
import itertools
import json
import math
import unittest

from shapely.geometry import Point, Polygon

from harness import festive_homes as homes
from harness.context import ROOT

METRE = 1 / 111320
FIXTURES = ROOT / "game/tests/fixtures"


def house(number, x, y, w=11, d=8.5, hole=(), **changes):
    ring = [(0, 0), (w, 0), (w, d), (0, d), (0, 0)]
    props = dict(use="residential", height_m=6.4, floors=2, fabric=dict(family="plaster", roof="gabled"))
    return dict(type="Feature", id=f"house-{number}", properties={**props, **changes},
                geometry=dict(type="Polygon", coordinates=[[[(x + dx) * METRE, (y + dy) * METRE] for dx, dy in r] for r in (ring, *hole)]))


def scene(features, **more):
    street = dict(properties=dict(kind="road"), geometry=dict(type="LineString", coordinates=[[-400 * METRE, 0], [400 * METRE, 0]]))
    return dict(bbox=[-500 * METRE, -500 * METRE, 500 * METRE, 500 * METRE], terrain=None, buildings=dict(features=features),
                geography=dict(features=[street]), **more)


def windows(spec, features, **more):
    return strings(dict(share=0, windows=spec), features, "windows", **more)


def doors(spec, features, **more):
    return strings(dict(share=0, doors=spec), features, "doors", **more)


def icicles(spec, features, **more):
    return strings(dict(share=0, icicles=spec), features, "icicles", **more)


def balconies(spec, features, **more):
    return strings(dict(share=0, balconies=spec), features, **more) | strings(dict(share=0, balconies=spec), features, "icicles", **more)


def gardens(spec, features, trees, **more):
    return strings(dict(share=0, gardens=spec), features, vegetation=dict(features=trees), **more)


def tree(number, x, y, form="birch", height=5, crown=2, **more):
    return dict(type="Feature", id=f"tree-{number}", geometry=dict(type="Point", coordinates=[x * METRE, y * METRE]),
                properties=dict(kind="tree", form=form, height_m=height, crown_diameter_m=crown, **more))


ROW = [house(k, -390 + 19 * k, 12) for k in range(40)]


def strings(spec, features, layer="strings", **more):
    """{(x, y, z, way, ...)} of all strings or things in windows, in centimetres."""
    _, files, _ = homes.compile_homes(spec, scene(features, **more), "homes")
    rows = [tuple(content[layer][i:i + 9]) for _, content in files if layer in content for i in range(0, len(content[layer]), 9)]
    return set(rows)


class FestiveHomesTests(unittest.TestCase):
    def test_the_choice_depends_on_the_seed_and_the_id_only(self):
        # These numbers are the promise: the same homes on every machine and with every version of Python.
        self.assertEqual([round(homes.dice("alder", f"house-{k}", "lights"), 6) for k in range(3)], [0.507758, 0.664587, 0.691289])
        spec = dict(seed="a", share=0.5)
        before = strings(spec, ROW)
        self.assertEqual(before, strings(spec, ROW[::-1]))
        self.assertNotEqual(before, strings(dict(spec, seed="b"), ROW))
        self.assertLess(before, strings(spec, [*ROW, house(4, -380, -300)]) | strings(dict(spec, share=1), ROW))
        renamed = [house("new", -390, 12), *ROW[1:]]
        own = {r for r in before | strings(spec, renamed) if r[0] < -37500}
        self.assertEqual(before - own, strings(spec, renamed) - own)

    def test_a_larger_share_or_a_new_thing_keeps_the_homes_that_are_lit(self):
        lit = [strings(dict(share=share), ROW) for share in (0, 0.3, 0.7, 1)]
        self.assertEqual(lit[0], set())
        self.assertTrue(lit[1] < lit[2] < lit[3])
        self.assertEqual(homes.compile_homes(dict(share=1), scene(ROW), "homes")[2], 40)
        for k in range(200):
            roll = lambda name: homes.dice("s", k, name)  # noqa: B023, E731
            first, second = (homes.ranking(w, roll)[0] for w in (dict(eaves=2, gable=1), dict(wreath=1, gable=1, eaves=2)))
            self.assertIn(second, (first, "wreath"))

    def test_strings_follow_the_side_of_the_street(self):
        eave = 640 - min(6.4 * 0.36, 8.5 * 0.37) * 100
        [string] = strings(dict(share=1, things=dict(eaves=1)), [house(1, 0, 12)])
        self.assertAlmostEqual(string[1], eave - 2, delta=1)
        self.assertAlmostEqual(string[2], -1200 + 13, delta=5)                 # south, where the street is
        self.assertEqual([abs(v) for v in string[3:6]], [1100, 0, 0])
        self.assertEqual(len(strings(dict(share=1, things=dict(gable=1)), [house(1, 0, 12, 8, 11)])), 2)
        # A roof without a gable to the street takes another edge; the outline has two eaves and four slopes.
        self.assertEqual(strings(dict(share=1, things=dict(gable=1)), [house(1, 0, 12)]), set())
        self.assertEqual(len(strings(dict(share=1, things=dict(gable=1, eaves=1e-9)), [house(1, 0, 12)])), 1)
        self.assertEqual(len(strings(dict(share=1, things=dict(outline=1)), [house(1, 0, 12)])), 6)
        terrace = [house(k, 11 * k, 12) for k in range(3)]
        self.assertEqual(len(strings(dict(share=1, things=dict(outline=1)), terrace)), 6 + 4)

    def test_who_is_left_alone(self):
        one = lambda **changes: strings(dict(share=1), [house(1, 0, 12, **changes)])  # noqa: E731
        self.assertTrue(one())
        for changes in (dict(use="public"), dict(fabric=None), dict(fabric=dict(family="plaster")), dict(fabric=dict(family="plaster", roof="flat")),
                        dict(w=3, d=3), dict(w=40, d=30), dict(height_m=None), dict(height_m=2), dict(height_m=14), dict(floors=5),
                        dict(vacant_treatment="dormant")):
            with self.subTest(changes=changes):
                self.assertEqual(one(**changes), set())
        self.assertEqual(strings(dict(share=1), [house(1, 0, 12)], architecture=[dict(target="house-1")]), set())
        self.assertEqual(strings(dict(share=1, without=["house-1"]), [house(1, 0, 12)]), set())
        yard = [[(4, 4), (4, 11), (11, 11), (11, 4), (4, 4)]]
        self.assertEqual(len(strings(dict(share=1, things=dict(outline=1)), [house(1, 0, 12, 15, 15, yard, fabric=dict(family="brick", roof="hipped"))])), 4)

    def test_windows_are_chosen_apart_and_leave_the_strings_as_they_were(self):
        spec = dict(seed="a", share=0.5)
        self.assertEqual(strings(spec, ROW, "windows"), set())
        self.assertEqual(strings(spec, ROW), strings(dict(spec, windows={}), ROW))
        few, many, every = (windows(dict(share=share), ROW) for share in (0.3, 0.7, 1))
        self.assertTrue(set() < few < many < every)
        self.assertEqual(windows(dict(share=0), ROW), set())
        self.assertEqual(many, windows(dict(share=0.7), ROW[::-1]))
        self.assertEqual(homes.compile_homes(dict(share=0, windows=dict(share=1)), scene(ROW), "homes")[2], 40)
        self.assertEqual({r[7] for r in windows(dict(share=1, things=dict(star=1, tree=0)), ROW)}, {1})
        zone = [[x * METRE, y * METRE] for x, y in ((-450, -99), (0, -99), (0, 99), (-450, 99))]
        west = strings(dict(share=0, neighbourhoods=[dict(polygon=zone, windows=dict(share=1))]), ROW, "windows")
        self.assertEqual(west, {r for r in every if r[0] < 0} & west)
        self.assertGreater(len(west), 15)

    def test_things_stand_in_panes_that_face_the_street(self):
        town = homes.Town(scene([house(1, 0, 12)]))
        self.assertEqual(len(town.windows(0)), 5)                                # two storeys of three, the door in one
        self.assertEqual(len(homes.Town(scene([house(1, 0, 12, fabric=dict(family="plaster", roof="flat"))])).windows(0)), 5)
        town = homes.Town(scene(ROW))
        panes = [[100 * v for v in (a[0], b[0], a[1], a[1] + high, a[2])] for k in range(len(ROW)) for a, b, high, _ in town.windows(k)]
        for x, y, z, dx, high, dz, _, thing, _ in windows(dict(share=1), ROW):
            self.assertTrue(any(left < x and x + dx < right and low - 1 < y and y + high < top and abs(z - wall - 2) < 1.1
                                for left, right, low, top, wall in panes), (x, y, z))
            self.assertEqual(dz, 0)
            self.assertAlmostEqual(dx, high * list(homes.WINDOW_THINGS.values())[thing][1], delta=2)
        for gap, seen in ((0.1, 0), (4, 0), (9, 5)):                              # another house in front
            self.assertEqual(len(homes.Town(scene([house(1, 0, 12), house(2, 0, 3.5 - gap)])).windows(0)), seen)

    def test_homes_without_a_window_for_it(self):
        one = lambda **changes: windows(dict(share=1), [house(1, 0, 12, **changes)])  # noqa: E731
        fabric = lambda family, roof="gabled", **more: dict(fabric=dict(family=family, roof=roof, **more))  # noqa: E731
        for changes in ({}, dict(w=25, d=12), fabric("shopfront"), fabric("plaster", "flat"), fabric("plaster", "dome"), dict(floors=None)):
            with self.subTest(changes=changes):
                self.assertTrue(one(**changes))
        for changes in (fabric("hall"), fabric("panel-loggia"), dict(fabric=dict(roof="flat")), dict(use="public"),
                        fabric("brick", apartment_entrances=[1]), dict(w=1.2, d=30), dict(w=40, d=30), dict(floors=5), fabric("shopfront") | dict(floors=1),
                        fabric("rendered", "flat") | dict(height_m=8), dict(height_m=2.6, floors=3), dict(vacant_treatment="dormant")):
            with self.subTest(changes=changes):
                self.assertEqual(one(**changes), set())

    def test_doors_are_chosen_apart_and_leave_the_rest_as_it_was(self):
        spec = dict(seed="a", share=0.5, windows=dict(share=0.5))
        self.assertEqual(strings(spec, ROW, "doors"), set())
        for layer in ("strings", "windows"):
            self.assertEqual(strings(spec, ROW, layer), strings(dict(spec, doors=dict(share=1)), ROW, layer))
        few, many, every = (doors(dict(share=share), ROW) for share in (0.3, 0.7, 1))
        self.assertTrue(set() < few < many < every)
        self.assertEqual((doors(dict(share=0), ROW), len(every), {r[7] for r in every}), (set(), 40, {3, 4, 5}))
        self.assertEqual(many, doors(dict(share=0.7), ROW[::-1]))
        self.assertEqual({r[7] for r in doors(dict(share=1, things=dict(wreath=1, lights=0)), ROW)}, {3})
        zone = [[x * METRE, y * METRE] for x, y in ((-450, -99), (0, -99), (0, 99), (-450, 99))]
        west = strings(dict(share=0, doors=dict(share=1), neighbourhoods=[dict(polygon=zone, doors=dict(share=0))]), ROW, "doors")
        self.assertEqual(west, {r for r in every if r[0] > 0})

    def test_an_ornament_is_on_the_door(self):
        # In the middle of the first of the two long walls of the ring, which are equally long.
        [[x, y, z, dx, high, dz, *_]] = doors(dict(share=1, things=dict(garland=1)), [house(1, 0, 12)])
        self.assertEqual((dx, y, high, dz), (165, 0, 245, 0))
        self.assertAlmostEqual(x, 550 - 165 / 2, delta=1)
        self.assertAlmostEqual(z, -1200 + 10, delta=5)
        [[x1, y1, z1, dx, high, *_]] = doors(dict(share=1, things=dict(wreath=1)), [house(1, 0, 12)])
        for found, wanted in ((dx, 55), (high, 55), (x1 + dx / 2, x + 165 / 2), (z1, z)):
            self.assertAlmostEqual(found, wanted, delta=1)
        self.assertAlmostEqual(y1 + high / 2, (100 + 245 - 32) / 2, delta=1)
        # Another house against it or close in front, also one that covers half of it only; a low wall does not count.
        for front, seen in ((dict(y=3.5), 0), (dict(y=2), 0), (dict(y=-1), 0), (dict(y=-3), 1), (dict(y=3.5, x=6), 0), (dict(y=3.5, x=6.6), 1), (dict(y=3.5, height_m=0.9), 1)):
            other = {**dict(x=0, use="public"), **front}
            with self.subTest(front=front):
                self.assertEqual(len(doors(dict(share=1), [house(1, 0, 12), house(2, **other)])), seen)

    def test_homes_without_a_door_for_it(self):
        one = lambda **changes: doors(dict(share=1), [house(1, 0, 12, **changes)])  # noqa: E731
        fabric = lambda family, roof="gabled", **more: dict(fabric=dict(family=family, roof=roof, **more))  # noqa: E731
        yard = [[(4, 4), (4, 11), (11, 11), (11, 4), (4, 4)]]
        for changes in ({}, dict(floors=None), dict(floors=1), fabric("plaster", "flat"), fabric("rendered", "flat") | dict(height_m=8), dict(w=15, d=15, hole=yard)):
            with self.subTest(changes=changes):
                self.assertEqual(len(one(**changes)), 1)
        for changes in (fabric("shopfront"), fabric("panel-loggia"), fabric("hall"), fabric("brick", apartment_entrances=[1]), dict(fabric=dict(roof="flat")),
                        dict(height_m=2.6), dict(w=40, d=30), dict(floors=5), dict(use="public"), dict(vacant_treatment="dormant")):
            with self.subTest(changes=changes):
                self.assertEqual(one(**changes), set())
        square = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
        self.assertIsNone(homes.door_of(square, house(1, 0, 0)["properties"], 0, lambda x, z: 0))

    def test_icicles_are_chosen_apart_and_leave_the_rest_as_it_was(self):
        spec = dict(seed="a", share=0.5, windows=dict(share=0.5), doors=dict(share=0.5))
        self.assertEqual(strings(spec, ROW, "icicles"), set())
        for layer in ("strings", "windows", "doors"):
            self.assertEqual(strings(spec, ROW, layer), strings(dict(spec, icicles=dict(share=1)), ROW, layer))
        few, many, every = (icicles(dict(share=share), ROW) for share in (0.3, 0.7, 1))
        self.assertTrue(set() < few < many < every)
        self.assertEqual((icicles(dict(share=0), ROW), len(every)), (set(), 40))
        self.assertEqual(many, icicles(dict(share=0.7), ROW[::-1]))
        zone = [[x * METRE, y * METRE] for x, y in ((-450, -99), (0, -99), (0, 99), (-450, 99))]
        west = strings(dict(share=0, neighbourhoods=[dict(polygon=zone, icicles=dict(share=1))]), ROW, "icicles")
        self.assertEqual(west, {r for r in every if r[0] < 0})
        # Along the same line as a string on that eave.
        self.assertEqual({r[:6] for r in every}, {r[:6] for r in strings(dict(share=1, things=dict(eaves=1)), ROW)})

    def test_icicles_end_above_the_door_and_the_windows(self):
        seen = 0
        for family, roof, tall, floors in itertools.product([*homes.PANES, "hall"], ["gabled", "shed", "hipped", "mansard", "round"], (2.6, 3.4, 4.2, 6.4, 11), (None, 1, 3)):
            props = dict(height_m=tall, floors=floors, fabric=dict(family=family, roof=roof))
            for k in range(3):
                town = homes.Town(scene([house(k, 0, 12, **props)]))
                door = homes.door_of(town.polygons[0], props, 0, lambda x, z: 0)
                tops = [a[1] + high * (72 / 56 if family == "rendered" else 1) for a, _, high, _ in homes.panes(town.polygons[0], props)] if family != "hall" else []
                for _, y, _, _, rise, _, _, drop, _ in icicles(dict(share=1), [house(k, 0, 12, **props)]):
                    self.assertEqual(rise, 0)
                    self.assertTrue(30 <= -drop <= 80)
                    self.assertGreater(y + drop, 100 * max(*tops, door[2] if door else 0) - 1.1, (props, k))
                    seen += 1
        self.assertGreater(seen, 200)

    def test_homes_without_room_for_icicles(self):
        one = lambda *more, **changes: icicles(dict(share=1), [house(1, 0, 12, **changes), *more])  # noqa: E731
        fabric = lambda family, roof="gabled", **more: dict(fabric=dict(family=family, roof=roof, **more))  # noqa: E731
        yard = [[(4, 4), (4, 11), (11, 11), (11, 4), (4, 4)]]
        for changes in ({}, dict(floors=None), fabric("shopfront"), dict(w=5.1, d=5), dict(w=35, d=20), dict(w=15, d=15, hole=yard) | fabric("brick", "hipped")):
            with self.subTest(changes=changes):
                self.assertEqual(len(one(**changes)), 1)
        for changes in (fabric("plaster", "flat"), fabric("plaster", "dome"), fabric("hall"), fabric("shopfront") | dict(floors=1), dict(fabric=dict(roof="gabled")),
                        fabric("brick", apartment_entrances=[1]), dict(w=8, d=11), dict(height_m=2.6, floors=1), dict(height_m=4, floors=1), dict(height_m=14)):
            with self.subTest(changes=changes):
                self.assertEqual(one(**changes), set())
        # An annex under the eave: a low one, one that reaches the icicles at one end only, and a neighbour beside the house.
        for annex, count in ((dict(height_m=3), 1), (dict(height_m=4.1, x=8), 0), (dict(height_m=4.1, x=11, w=6), 1)):
            with self.subTest(annex=annex):
                self.assertEqual(len(one(house(2, **{**dict(x=0, y=9, w=3, d=3, use="public"), **annex}))), count)

    def test_each_balcony_chooses_for_itself(self):
        block = lambda number=1, x=0, y=12, w=60, d=12, **more: house(number, x, y, w, d, **{**dict(  # noqa: E731
            height_m=15.4, floors=5, fabric=dict(family="panel", roof="flat")), **more})
        few, many, every = (balconies(dict(share=share), [block()]) for share in (0.1, 0.6, 1))
        self.assertTrue(set() < few < many < every)
        self.assertEqual(len(every), 2 * 6 * 4)                                  # two long walls, every third of 18 bays, four floors
        self.assertGreater(min(len({r[k] for r in every}) for k in (6, 7, 8)), 3)
        self.assertEqual({r[7] > 0 for r in every}, {True, False})
        self.assertTrue(all(r[7] > 0 for r in balconies(dict(share=1, things=dict(string=1)), [block()])))
        # The front stands 85 cm out, with the lights 6 cm before it. The unit on the roof lowers the storeys.
        storey, half = (15.4 - 0.25 - 0.8 - 0.48) / 5, 0.38 * 60 / 18 - 0.1
        for r in every:
            self.assertAlmostEqual(min(abs(r[2] + 1200 - 91), abs(r[2] + 2400 + 91)), 0, delta=5)
        self.assertTrue(all(abs(abs(r[3]) - 200 * half) < 2 for r in every))
        self.assertEqual({r[1] for r in every}, {round(100 * (0.48 + k * storey + 0.78)) for k in range(1, 5)})
        # Other lights stay as they were, and a block has none of them.
        homes_and_block = [*ROW, block("block", 0, 60)]
        spec = dict(seed="a", share=0.5, windows={}, doors={}, icicles={})
        for layer in ("strings", "icicles", "windows", "doors"):
            before, after = (strings(s, homes_and_block, layer) for s in (spec, dict(spec, balconies={})))
            self.assertEqual(before, strings(spec, ROW, layer))
            self.assertEqual(before, {r for r in after if r[2] > -5000})
        for gap, count in ((4, 24), (8, 48)):                                    # another building behind the block
            self.assertEqual(len(balconies(dict(share=1), [block(), block(2, y=24 + gap, use="public")])), count)

    def test_blocks_without_a_railing_for_it(self):
        one = lambda ring=(), family="panel", roof="flat", more={}, **props: balconies(dict(share=1), [house(1, 0, 12, 60, 12, ring, **{**dict(  # noqa: B006, E731
            height_m=15.4, floors=5, fabric=dict(family=family, roof=roof, **more)), **props})])
        for family in homes.RAILINGS:
            self.assertTrue(one(family=family) and one(family=family, roof="gabled", height_m=18) and one(family=family, floors=None), family)
        for family in ("rendered", "plaster", "panel-loggia", "panel-renovated", "office"):
            self.assertEqual(one(family=family), set(), family)
        yard = [[(9, 5), (9, 7), (50, 7), (50, 5), (9, 5)]]
        for left_out in (dict(ring=yard), dict(floors=1), dict(use="public"), dict(more=dict(roof_housings=[1])), dict(vacant_treatment="dormant"),
                         dict(roof_plan=dict(finish="tile")), dict(family="panel-balcony", more=dict(panel_entrances=[[0, 0]]))):
            with self.subTest(left_out=left_out):
                self.assertEqual(one(**left_out), set())
        # Every way to cut the outline into triangles must leave room for the unit.
        self.assertTrue(homes.has_plant([(0, 0), (60, 0), (60, 12), (0, 12)]))
        self.assertFalse(homes.has_plant([(0, 0), (60, 0), (60, 6), (0, 6)]))

    def test_one_tree_of_a_garden_is_chosen_and_the_rest_stays_as_it_was(self):
        trees = [tree(f"{k}-{i}", -384 + 19 * k + 4 * i, 25) for k in range(40) for i in range(2)]
        lit = [gardens(dict(share=share), ROW, trees) for share in (0, 0.3, 1)]
        self.assertEqual(lit[0], set())
        self.assertTrue(lit[1] < lit[2])
        self.assertEqual(len(lit[2]), 40 * 32)          # one of the two, with two strings on each of its 16 limbs
        self.assertEqual(lit[2], gardens(dict(share=1), ROW[::-1], trees[::-1]))
        # A tree that the map adds takes over some gardens and leaves the others as they are.
        more = gardens(dict(share=1), ROW, [*trees, *(tree(f"new-{k}", -388 + 19 * k, 25) for k in range(40))])
        self.assertTrue(20 * 32 < len(more & lit[2]) < 34 * 32)
        spec = dict(seed="a", share=0.5, windows={}, doors={}, icicles={})
        for layer in ("strings", "windows", "doors", "icicles"):
            before, after = (strings(s, ROW, layer, vegetation=dict(features=trees)) for s in (spec, dict(spec, gardens={})))
            self.assertEqual(before, {r for r in after if r[2] > -2300} if layer == "strings" else after)
        self.assertEqual(before, strings(spec, ROW, "icicles"))

    def test_trees_that_belong_to_no_garden(self):
        def lit(tree, *others, home=house(1, 0, 12), ways=(), **more):
            town = scene([home, *others], vegetation=dict(features=[tree]), **more)
            town["geography"]["features"] += ways
            files = homes.compile_homes(dict(share=0, gardens=dict(share=1)), town, "homes")[1]
            return bool(files)

        def way(x, kind, **props):
            return dict(properties=dict(kind=kind, **props), geometry=dict(type="LineString", coordinates=[[x * METRE, 5 * METRE], [x * METRE, 50 * METRE]]))

        def cover(name, tag):
            ring = [[x * METRE, y * METRE] for x, y in ((-9, 21), (30, 21), (30, 40), (-9, 40), (-9, 21))]
            return dict(land_cover=dict(features=[dict(properties=dict(cover=name, sourceTag=tag), geometry=dict(type="Polygon", coordinates=[ring]))]))

        behind = tree(1, 5, 25)
        self.assertTrue(lit(behind) and lit(tree(1, 5, 25, "conifer")) and lit(behind, **cover("lawn", "landuse=grass")) and lit(behind, **cover("meadow", "leisure=garden")))
        for away in (tree(1, 5, 32), tree(1, 5, 21), tree(1, 5, 25, height=12), tree(1, 5, 25, height=1), tree(1, 5, 25, "dead"), tree(1, 5, 25, "stump"),
                     tree(1, 5, 25, None), tree(1, 5, 25, indoor=True), tree(1, 5, 25, crown=14), tree(1, 5, 6)):
            with self.subTest(away=away):
                self.assertFalse(lit(away))
        for ground in (("woodland", "natural=wood"), ("meadow", "leisure=park"), ("lawn", "landuse=cemetery"), ("parking", "amenity=parking"), ("paving", None)):
            with self.subTest(ground=ground):
                self.assertFalse(lit(behind, **cover(*ground)))
        beside = tree(1, 17, 16)                         # 6 m from the wall
        for ways, seen in (((), True), ([way(20, "path", width=2)], True), ([way(18, "path", width=2)], False), ([way(14, "path", width=2)], False), ([way(23, "road", width=5)], False),
                           ([way(23, "road", width=5, highway="service")], True), ([way(14, "road", width=1, highway="service")], False), ([way(18, "path", tunnel=True)], True)):
            with self.subTest(ways=ways):
                self.assertEqual(lit(beside, ways=ways), seen)
        # The nearest building decides, and it needs to be a small home.
        self.assertFalse(lit(beside, house(2, 21, 12, use="public")))
        self.assertTrue(lit(beside, house(2, 26, 12, use="public")))
        self.assertFalse(lit(tree(1, 5, 25), home=house(1, 0, 12, height_m=14, floors=4)))

    def test_the_first_neighbourhood_that_holds_a_home_counts(self):
        square = lambda x0, x1: [[x * METRE, y * METRE] for x, y in ((x0, -99), (x1, -99), (x1, 99), (x0, 99))]  # noqa: E731
        spec = dict(share=1, neighbourhoods=[dict(polygon=square(-450, 0), share=0), dict(polygon=square(-450, 200), palettes=dict(cool=1))])
        rows = strings(spec, ROW)
        self.assertGreater(min(r[0] for r in rows), -2000)
        self.assertEqual({r[6] for r in rows if r[0] < 18000}, {list(homes.PALETTES).index("cool")})
        self.assertGreater(len({r[6] for r in rows if r[0] > 21000}), 1)

    def test_a_file_for_each_square_kilometre(self):
        far = scene([house(1, 0, 12), house(2, 1300, 12)])
        index, files, lit = homes.compile_homes(dict(share=1), far, "homes")
        self.assertEqual((index["status"], lit, [round(at[0] / METRE) for at, _ in files]), ("Synthetic", 2, [0, 1000]))
        self.assertTrue(all(abs(v) < 60000 for _, content in files for v in content["strings"]))
        self.assertEqual(homes.compile_homes({}, scene([]), "homes")[1:], ([], 0))

    def test_mistakes_are_named(self):
        bow = [[0, 0], [METRE, METRE], [METRE, 0], [0, METRE]]
        for spec, message in ((dict(shares=1), "unknown keys: shares"), (dict(share=1.1), "from 0 to 1"), (dict(share=-1), "at least 0"),
                              (dict(share=True), "finite"), (dict(things=dict(rocket=1)), "unknown keys: rocket"), (dict(palettes=["warm"]), "object"),
                              (dict(palettes=dict(warm=0)), "weight above 0"), (dict(palettes=dict(warm=1, cool=-1)), "at least 0"), (dict(seed=7), "text"),
                              (dict(windows=dict(shares=1)), "windows of .* unknown keys: shares"), (dict(windows=dict(share=2)), "windows of .* from 0 to 1"),
                              (dict(windows=dict(things=dict(eaves=1))), "unknown keys: eaves"), (dict(windows=None), "object"), (dict(doors=dict(things=dict(star=1))), "doors of .* unknown keys: star"),
                              (dict(doors=dict(share=-1)), "doors of .* at least 0"), (dict(icicles=dict(things={})), "icicles of .* unknown keys: things"),
                              (dict(icicles=dict(share=2)), "icicles of .* from 0 to 1"), (dict(balconies=dict(things=dict(star=1))), "balconies of .* unknown keys: star"), (dict(gardens=dict(things={})), "gardens of .* unknown keys: things"),
                              (dict(without=["house-x"]), "No building has the id house-x"),
                              (dict(neighbourhoods=[dict(share=1)]), "needs polygon"), (dict(neighbourhoods=[dict(polygon=bow)]), "crosses itself")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                homes.compile_homes(spec, scene(ROW), "homes")

    def test_the_roof_edges_are_those_the_game_is_tested_with(self):
        for case in json.loads((FIXTURES / "festive-roofs.json").read_text()):
            edges = list(homes.roof_edges(Polygon(case["rings"][0], case["rings"][1:]), 6.4, case["roof"]))
            self.assertEqual(len(edges), len(case["edges"]), case["roof"])
            for (a, b, out, _), known in zip(edges, case["edges"]):
                self.assertLess(math.dist([*a, *b], known), 0.01, case["roof"])
                middle = (a[0] + b[0]) / 2 + 0.1 * out[0], (a[2] + b[2]) / 2 + 0.1 * out[1]
                self.assertFalse(Polygon(case["rings"][0]).covers(Polygon([middle, (middle[0] + 1e-3, middle[1]), (middle[0], middle[1] + 1e-3)])))

    def test_the_windows_are_those_the_game_is_tested_with(self):
        for case in json.loads((FIXTURES / "festive-windows.json").read_text()):
            found = [[*a, *b, high] for a, b, high, _ in homes.panes(Polygon(case["rings"][0], case["rings"][1:]), case["properties"])]
            self.assertEqual(len(found), len(case["windows"]), case["properties"])
            for row, known in zip(found, case["windows"]):
                self.assertLess(math.dist(row, known), 0.01, case["properties"])

    def test_the_railings_are_those_the_game_is_tested_with(self):
        for case in json.loads((FIXTURES / "festive-balconies.json").read_text()):
            found = [[*a, *b] for a, b, _, _ in homes.railings(Polygon(case["rings"][0]), case["properties"])]
            self.assertEqual(len(found), len(case["railings"]), case["properties"])
            for row, known in zip(found, case["railings"]):
                self.assertLess(math.dist(row, known), 0.01, case["properties"])

    def test_the_strings_on_trees_are_those_the_game_is_tested_with(self):
        for case in json.loads((FIXTURES / "festive-trees.json").read_text()):
            found = [[*a, *b] for a, b in homes.tree_strings(case["tree"], 0, 0, 0)]
            self.assertEqual(len(found), len(case["strings"]), case["tree"]["id"])
            for row, known in zip(found, case["strings"]):
                self.assertLess(math.dist(row, known), 0.01, case["tree"]["id"])

    def test_the_doors_are_those_the_game_is_tested_with(self):
        for case in json.loads((FIXTURES / "festive-doors.json").read_text()):
            ground = lambda x, z: case["slope"][0] * x + case["slope"][1] * z  # noqa: B023, E731
            polygon = Polygon(case["rings"][0], case["rings"][1:])
            a, b, high, out = homes.door_of(polygon, case["properties"], max(ground(*p) for p in case["rings"][0]), ground)
            self.assertLess(math.dist([*a, *b, high], case["door"]), 0.01, case["properties"])
            self.assertFalse(polygon.contains(Point((a[0] + b[0]) / 2 + 0.1 * out[0], (a[2] + b[2]) / 2 + 0.1 * out[1])))


if __name__ == "__main__":
    unittest.main()
