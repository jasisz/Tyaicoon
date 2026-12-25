# SPDX-License-Identifier: GPL-3.0-or-later
import json
import math
import unittest

from harness import festive_homes as homes
from harness import front_doors as doors
from harness.context import ROOT
from harness.geo import LocalFrame

FRAME = LocalFrame([0, 0])
FIXTURE = ROOT / "game/tests/fixtures/door-steps.json"
BOX = [(0, 0), (14, 0), (14, 9), (0, 9)]


def at(points):
    """Metres east and north to a geometry's coordinates."""
    return [list(FRAME.unproject(x, -y)) for x, y in points]


def house(corners, x=0, y=0, family="plaster", **fabric):
    ring = [(x + dx, y + dy) for dx, dy in [*corners, corners[0]]]
    return dict(type="Feature", id=f"{x}/{y}", geometry=dict(type="Polygon", coordinates=[at(ring)]),
                properties=dict(use="residential", height_m=6.4, floors=2, fabric=dict(family=family, roof="gabled", **fabric)))


def road(*points, kind="road", **props):
    return dict(properties=dict(dict(kind=kind, highway="residential"), **props), geometry=dict(type="LineString", coordinates=at(points)))


def street(y, **props):
    return road((-300, y), (300, y), **props)


def scene(buildings, *roads):
    return dict(bbox=[-0.003, -0.003, 0.003, 0.003], terrain=None, buildings=dict(features=buildings), geography=dict(features=list(roads)))


def side(building):
    """The way the wall with the door looks: E, N, W or S."""
    ring = [FRAME.project(*c) for c in building["geometry"]["coordinates"][0]]
    k = doors.door_wall(ring, building["properties"]["fabric"].get("door"))
    (ax, az), (bx, bz), _ = doors.walls_of(ring)[k]
    turn = 1 if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:])) > 0 else -1
    return "ENWS"[round(math.atan2(turn * (bx - ax), turn * (bz - az)) / (math.pi / 2)) % 4]


def turned(buildings, *roads):
    built = scene(buildings, *roads)
    doors.turn_doors(built)
    return [side(b) for b in built["buildings"]["features"]]


class FrontDoorTests(unittest.TestCase):
    def test_a_door_turns_to_the_road_and_one_that_faces_it_stays(self):
        self.assertEqual(turned([house(BOX)]), ["S"])                          # no road: the first of the longest walls
        for corners in (BOX, BOX[::-1], BOX[2:] + BOX[:2]):
            self.assertEqual(turned([house(corners)], street(-12)), ["S"])
            self.assertEqual(turned([house(corners)], street(20)), ["N"])
            self.assertEqual(turned([house(corners)], road((25, -200), (25, 200))), ["E"])
        built = scene([house(BOX), house(BOX, 40)], street(-12))
        self.assertEqual(doors.turn_doors(built), 0)
        self.assertFalse(any("door" in b["properties"]["fabric"] for b in built["buildings"]["features"]))
        self.assertEqual(doors.turn_doors(scene([house(BOX)], street(20))), 1)

    def test_the_place_is_the_middle_of_the_wall(self):
        building = house(BOX, 30, 40)
        doors.turn_doors(scene([building], road((52, -200), (52, 200))))
        self.assertEqual(building["properties"]["fabric"]["door"], [7, 0])

    def test_the_nearest_street_counts_and_a_path_or_a_back_road_less(self):
        self.assertEqual(turned([house(BOX)], street(-30), street(19)), ["N"])
        self.assertEqual(turned([house(BOX)], street(-13), street(19)), ["N"])
        self.assertEqual(turned([house(BOX)], street(19), road((24, -200), (24, 200))), ["N"])      # a corner: the longer wall
        self.assertEqual(turned([house(BOX)], street(39), road((20, -200), (20, 200))), ["E"])      # unless its road is far
        for back in (dict(kind="path", highway="footway"), dict(highway="service"), dict(highway="track")):
            self.assertEqual(turned([house(BOX)], street(-5, **back), street(27)), ["N"])
            self.assertEqual(turned([house(BOX)], street(14, **back)), ["N"])

    def test_roads_that_nobody_walks_on_or_that_are_far_do_not_count(self):
        for props in (dict(highway="motorway"), dict(highway="trunk_link"), dict(tunnel=True), dict(indoor=True), dict(foot="no"), dict(kind="bridge")):
            self.assertEqual(turned([house(BOX)], street(20, **props)), ["S"], props)
        self.assertEqual(turned([house(BOX)], street(95)), ["S"])

    def test_a_wall_behind_a_neighbour_an_annex_or_a_wing_gets_no_door(self):
        self.assertEqual(turned([house(BOX), house(BOX, 0, 9)], street(26)), ["S", "N"])            # back to back
        self.assertEqual(turned([house(BOX), house([(0, 0), (5, 0), (5, 3), (0, 3)], 4.5, 9.4, "service")], street(20))[0], "S")
        court = [(0, 0), (30, 0), (30, 20), (24, 20), (24, 6), (6, 6), (6, 20), (0, 20)]
        self.assertEqual(turned([house(court)], street(40)), ["N"])
        narrow = [(0, 0), (3.5, 0), (3.5, 12), (0, 12)]
        self.assertEqual(turned([house(narrow)], street(20)), ["E"])                               # too short for a door

    def test_known_entrances_and_buildings_without_a_single_door_are_left_alone(self):
        for building in (house(BOX, apartment_entrances=[[0, -4.5]]), house(BOX, door=[-7, 0]), house(BOX, family="panel-loggia"),
                         house(BOX, family="canopy"), house(BOX, family="service")):
            before = json.dumps(building)
            self.assertEqual(doors.turn_doors(scene([building], street(20))), 0)
            self.assertEqual(json.dumps(building), before)
        parts = house(BOX)
        parts["geometry"] = dict(type="MultiPolygon", coordinates=[parts["geometry"]["coordinates"], house(BOX, 40)["geometry"]["coordinates"]])
        self.assertEqual(doors.turn_doors(scene([parts, dict(parts, properties={})], street(20))), 0)

    def test_the_order_of_the_map_does_not_matter(self):
        town = [house(BOX, 20 * k, 30 * (k % 3), family=("brick", "shopfront")[k % 2]) for k in range(-6, 6)]
        roads = [street(-8), street(24), street(52), road((3, -200), (3, 200), kind="path"), road((-90, -200), (90, 200))]
        sides = dict(zip((b["id"] for b in town), turned(json.loads(json.dumps(town)), *roads)))
        again = json.loads(json.dumps(town[::-1]))
        self.assertEqual(sides, dict(zip((b["id"] for b in again), turned(again, *roads[::-1]))))

    def test_strings_windows_ornaments_and_icicles_follow_the_door(self):
        # The nearest road is a motorway in the south. The door and the street side are in the north.
        building = house(BOX)
        built = scene([building], street(-6, highway="motorway"), street(22))
        spec = dict(share=1, things=dict(eaves=1), windows=dict(share=1), doors=dict(share=1), icicles=dict(share=1))
        rows = lambda: {name: [[*content[name][i:i + 3]] for i in range(0, len(content[name]), 9)]  # noqa: E731
                        for _, content in homes.compile_homes(spec, built, "homes")[1] for name in ("strings", "windows", "doors", "icicles")}
        self.assertTrue(all(z > -50 for found in rows().values() for *_, z in found))
        doors.turn_doors(built)
        self.assertEqual(side(building), "N")
        self.assertTrue(all(z < -850 for found in rows().values() for *_, z in found))


    def test_icicles_and_a_turned_door_share_an_eave(self):
        # The long eaves are in the south and the north. The door turns to the north, and the icicles hang above it.
        building = house(BOX)
        built = scene([building], street(22))
        doors.turn_doors(built)
        town = homes.Town(built)
        self.assertEqual(side(building), "N")
        rows = list(homes.icicles_of(town, 0, lambda question: 0.99))
        self.assertEqual(len(rows), 1)
        (a, b, long), (left, _, high, out) = rows[0], town.door(0)
        self.assertGreater(out[1] * a[2] + out[0] * a[0], 9)            # on the side the door looks to
        self.assertTrue(min(a[0], b[0]) < left[0] < max(a[0], b[0]))
        self.assertGreater(a[1] - long, left[1] + high)                 # and they end above it


def slope(building, gx, gy, *roads):
    """A scene on ground that rises by gx metres for each metre east and gy for each metre north, 0 in the middle."""
    built, n = scene([building], *roads), 41
    west, south, east, north = built["bbox"]
    at = lambda c, r: FRAME.project(west + (east - west) * c / (n - 1), north - (north - south) * r / (n - 1))  # noqa: E731
    built["terrain"] = dict(bbox=built["bbox"], columns=n, rows=n, elevations=[gx * x - gy * z for r in range(n) for c in range(n) for x, z in (at(c, r),)])
    return built


def flights():
    """Doors above sloping ground with the steps that the build plans for them. The game draws the same ones
    (game/tests/building-fabric.test.js)."""
    out = []
    for corners, gx, gy, roads in ((BOX, 0, 0.04, ()), (BOX, 0.03, 0.11, ()), (BOX[::-1], -0.03, 0.11, ()), (BOX, 0, 0.3, ()), (BOX, 0, 0.05, (street(-1),))):
        building = house(corners)
        built = slope(building, gx, gy, *roads)
        fabric = building["properties"]["fabric"]
        fabric["door"] = [0, -4.5]
        doors.set_steps(built)
        ground = lambda x, z: gx * x - gy * z  # noqa: B023, E731
        ring = [FRAME.project(*c) for c in building["geometry"]["coordinates"][0]]
        spot = doors.door_spot("plaster", doors.walls_of(ring)[doors.door_wall(ring, fabric["door"])])
        made = fabric["steps"] != "down" and doors.flight(spot, (0, 1), fabric["steps"], max(ground(*p) for p in ring), ground)
        out.append(dict(ring=[[round(v, 6) for v in p] for p in ring], properties=building["properties"], slope=[gx, -gy],
                        steps=made[1] if made else 0, area=[round(v, 3) for v in made[0].bounds] if made else None))
    return out


class DoorStepTests(unittest.TestCase):
    def steps(self, gy, *roads, others=(), corners=BOX, gx=0.0):
        building = house(corners)
        building["properties"]["fabric"]["door"] = [0, -4.5]
        built = slope(building, gx, gy, *roads)
        built["buildings"]["features"] += others
        doors.set_steps(built)
        return building["properties"]["fabric"].get("steps")

    def test_a_door_near_the_ground_has_no_steps_and_a_high_one_a_flight_along_the_wall(self):
        self.assertIsNone(self.steps(0.01))
        self.assertIsNone(self.steps(-0.1))                       # the door is on the high side
        self.assertEqual(self.steps(0.04), "out")
        self.assertIn(self.steps(0.11), ("left", "right"))
        self.assertEqual((self.steps(0.11, gx=0.03), self.steps(0.11, gx=-0.03)), ("right", "left"))      # to the higher ground
        self.assertEqual(self.steps(0.3), "down")                 # nobody climbs to 2.7 m

    def test_steps_keep_off_roads_and_neighbours_but_not_off_the_path_to_the_door(self):
        self.assertEqual(self.steps(0.05, street(-3)), "down")
        self.assertEqual(self.steps(0.05, street(-6)), "out")
        self.assertEqual(self.steps(0.05, others=[house(BOX, 0, -9.9)]), "down")
        self.assertEqual(self.steps(0.05, road((8, -1.2), (8, -30), kind="path")), "out")
        self.assertEqual(self.steps(0.05, street(-1.5, kind="path")), "down")

    def test_the_flights_are_those_the_game_is_tested_with(self):
        self.assertEqual(flights(), json.loads(FIXTURE.read_text()))

    def test_ornaments_know_where_the_door_is(self):
        for gy, *roads in ((0.05,), (0.05, street(-3)), (0.3,)):
            building = house(BOX)
            fabric = building["properties"]["fabric"]
            fabric["door"] = [0, -4.5]
            built = slope(building, 0, gy, *roads)
            before = homes.Town(built).door(0)
            doors.set_steps(built)
            town = homes.Town(built)
            left, right, high, _ = town.door(0)
            floor, low = town.foot(town.polygons[0]), town.ground((left[0] + right[0]) / 2, 0)
            self.assertAlmostEqual(before[2], floor + 2.45 - low, places=2)          # the tall door of an older scene
            self.assertAlmostEqual(high, 2.45)
            self.assertAlmostEqual(left[1], floor if fabric["steps"] == "out" else low, places=2)
            wreath, = homes.ornament_of(town, 0, dict(wreath=1), lambda question: 0)
            self.assertAlmostEqual(wreath[0][1], left[1] + (1 + 2.45 - 0.32 - homes.WREATH_M) / 2)      # in the middle of the pane

    def test_a_hatch_under_a_low_eave_stays_without_an_ornament(self):
        building = house(BOX)
        building["properties"].update(height_m=2, floors=1)
        building["properties"]["fabric"]["roof"] = "flat"
        built = slope(building, 0, -0.01, street(-20))
        doors.turn_doors(built)
        doors.set_steps(built)
        self.assertIsNone(homes.Town(built).door(0))


if __name__ == "__main__":
    unittest.main()
