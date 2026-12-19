# Build a district

[Home](../README.md) · [Research a city](RESEARCH.md) · [Scene format](SCENES.md) · [Package and deploy](DEPLOY.md)

Starting with a place name? Follow the [research guide](RESEARCH.md) first to choose a small extent, find a map and record its terms.

## 1. Put the area beside its source

Create a directory outside the checkout for your input. Save a small, uncompressed OpenStreetMap XML extract there as `district.osm`. Include the referenced nodes, ways and multipolygon members, even when they fall beyond the boundary. The district builder reads this XML locally. It does not import a PBF or fetch a missing street.

Save an `area.json` in that directory. The numbers below are an example window. Replace them with your extract's bounds and record its actual snapshot date.

```json
{
  "id": "my-district",
  "title": "My district",
  "bbox": [-2.001, 38.999, -1.999, 39.001],
  "osm_file": "district.osm",
  "source": {
    "name": "OpenStreetMap contributors",
    "url": "https://www.openstreetmap.org/copyright",
    "license": "ODbL 1.0",
    "date": "2026-01-01",
    "status": "Observed"
  },
  "traffic": true,
  "tile_size_m": 125
}
```

- Give each area a unique lowercase ID with letters, digits and hyphens. Builds with the same ID share an output directory.
- Coordinates are WGS84 decimal degrees in **west, south, east, north** order. Keep the window small and on one side of the antimeridian. Distances use a local approximation centred on the area.
- Paths in the profile resolve from the profile's directory. The `city` launcher resolves command-line paths from the repository root. Absolute paths work everywhere.
- `Observed` describes the origin of the map. A tagged height can still be estimated. For invented maps, use `Synthetic` and your own source details as in [Orchard Grove](../examples/orchard/area.json).

## 2. Compile and check

Run these commands from the repository root, substituting your actual path.

```sh
./city build /path/to/area.json --tiles --preview
./city verify my-district
./city verify my-district-tiles --against my-district
```

The first build writes both outputs under `generated/`. To use another directory, pass `--output /path/to/builds`. For subsequent commands, give the path to the specific scene directory. Use a dedicated output folder for each bundle. Re-exporting replaces its manifest and prunes superseded tile files.

### What changes when you edit a file?

The stages track configuration values, code, files and upstream results. Changing the tree positions invalidates the XML-dependent work. Changing a tower cap only affects stages that use the architecture catalogue. Compare the `hits`, `runs` and `stages` entries of `stages.json` after two builds. Timing data and the local cache path can vary. Compare the scene hash in `sources.json` for content identity.

A repeated `--tiles` build checks the contents of the existing render, properties and fact files before reusing them. Keep the output directory between runs. A changed model or terrain window can rebuild just the affected tiles. Large batches of changed tiles are compressed and written in parallel. Builds targeting the same district directory run one at a time.

The cache format changed with the reuse of models, tiles and facts. Stage-cache entries from before it are not read: the first build of every district after the update runs cold once.

Use `--no-stage-cache` to recompute stages, models, tiles and facts without reading or updating build receipts. Use `--cache` or `CITY_CACHE` to select an external directory you own. The defaults are `~/Library/Application Support/Tyaicoon/sources` on macOS and `$XDG_DATA_HOME/tyaicoon/sources` on Linux, falling back to `~/.local/share/tyaicoon/sources`. Intermediate data lives under `.stages/`. Keep the cache local and separate from any files you publish.

## 3. Add detail when you have evidence

### Terrain

Ground defaults to a flat synthetic surface at zero metres. Set `elevation_m` for another constant height, or supply `terrain_file` with a grid that matches the exact area bounds. The file takes this form.

```json
{
  "bbox": [-2.001, 38.999, -1.999, 39.001],
  "columns": 3,
  "rows": 2,
  "elevations": [8, 8, 9, 7, 7, 8],
  "source": "Illustrative slope",
  "datum": "Local metres"
}
```

Rows run north to south and samples within a row run west to east. All values must be finite. Record credits and terms for a real grid in the area's `sources` array. The SVG draws a flat diagram even when the JSON contains relief.

For local point clouds follow [the LiDAR workflow](FIELDWORK.md#2-measure-the-ground-and-roofs). Use `./city qa ID-tiles --against ID --require terrain` to check the resulting tile boundaries. Add `--max-ground-gap METRES` when you need an explicit limit on interpolated ground. A seam check can pass even if the source datum is unknown or a whole bank was interpolated.

### Trees and reviewed gaps

Start with mapped trees. For inventory records, install `requirements-city.txt` and use [match_inventory](../harness/tree_inventory.py) in a local adapter. Pass the mapped features, pairs of coordinates and attributes, a projection in metres and the local record ID field. Only reciprocal neighbours within 4 m with a 1 m margin on both sides are joined. Review ambiguous IDs and keep local species codes, dates and provider rules with the adapter.

To populate unobserved woodland, set `"woodland_fill": true` and `"woodland_origin": [longitude, latitude]` in the area profile, using the same numeric origin in adjacent districts. Start with resolved land cover that excludes roads and buildings. A stride of 1, 2 or 3 in `woodland_stride` thins the same synthetic 9 m grid. A component containing observations is left alone unless its cover ID appears in `sparse_woodlands`. Sparse fill keeps 9 m from observations and 2.5 m from edges.

Use `tree_clearance` for reviewed conflicts, for example `{"street-id":["tree-id"]}`. Only trunks that still intersect that ground street are withheld. Bridge and tunnel reviews require separate evidence. These optional passes exclude points inside building and water polygons. Inspect `metrics.vegetation` and the game, including both banks and neighbouring tiles. Keep observed locations in the inventory.

### Buildings

The harness retains a whole building polygon when it intersects the window. It uses a supported `height` tag first, then `building:levels` times 3.2 m, then a size-based fallback. To supply a documented local height, put a `building_overrides` object in your area and key it by an ID from the scene. Each height needs `height_m`, `height_status`, `height_method` and a reference `url`. Include the source terms in `sources`.

For a procedural landmark, start with the [harbor tower](../examples/harbor/architecture.json). The target identifies a mapped feature. The recipe receives its footprint in metres, with the origin at its centroid. Dimensions, colours and anchors stay in the catalogue. The available recipes include tiered towers, domes, heritage blocks, measured volumes, construction sites, street hotels, retail stores and ribbon blocks.

For a simple rectangular hall, use [`gabled_hall`](../harness/gabled_hall.py). The ridge follows the long axis. Try this entry in a copy of Orchard Grove by saving the array as `hall.json` and setting `"architecture_file": "hall.json"` in `area.json`. The eave and ridge heights are measured above local ground. Choose a different recipe for a courtyard or an irregular plan.

```json
[
  {
    "target": "building-osm-way-109",
    "recipe": "gabled_hall",
    "params": {"eave_m": 7, "peak_m": 10, "wall": "#ddc59b", "roof": "#93583c"},
    "evidence": "Synthetic study of a school hall",
    "sources": [{"name": "Orchard Grove", "url": "urn:tyaicoon:example:orchard", "license": "GPL-3.0-or-later", "date": "2026-12-16", "status": "Synthetic"}]
  }
]
```

### Ordinary buildings

Every footprint without an architectural model gets a `fabric` record. It names a renderer **family** (`plaster`, `brick`, `timber`, `panel`, `office`, `hall`, `shopfront`, `service` or `canopy`), a roof, the `rule` that chose the family and the `evidence` behind it: **Observed** (a mapped wall material), **Derived** (a mapped building type or supplied use), **Estimated** (context, size, form or age) or **Synthetic** (a fallback, nothing known). A fallback rule also sets `review: true`. Rules are data. The built-in set lives in [fabric_rules.json](../harness/fabric_rules.json). A city adds its own in `building_fabric_file`. Area rules come first, then city rules, then the built-in ones, and the first rule that matches wins.

A rule reads these facts. A missing fact fails any condition that needs it, so a rule about the year never fires on a building without one.

| Fact | Where it comes from |
| --- | --- |
| `kind` | The mapped building type. |
| `use` | `properties.activity.use` when present, else `properties.use_hint.use`, else the mapped use the build stored as `properties.use`. An adapter that knows the use of a building (a premises register, say) sets `use_hint = {"use": ..., "evidence": ..., "source": ...}` in a stage before `architecture`. The vocabulary is the one in [osm_activity.py](../harness/osm_activity.py). |
| `context` | The zone the building stands in (below), else `default_context`, else `mixed`. |
| `wall` | The mapped `finish.wall_material`. |
| `height_m`, `area_m2`, `floors` | The scene properties. |
| `height_status` | The status the build gave the height: `Observed`, `Derived`, `Estimated` or `Synthetic`. A height from a mapped storey count or a size guess is not a measurement; a rule can tell (see the built-in small shop below). A building without the property has no `height_status`. |
| `year`, `era` | `properties.year_built`, which the OpenStreetMap adapter fills from a `start_date` written as a year, month or day (`year_source` links the object). `era` is the first entry of the profile's `eras` that contains the year. |
| `form`, `depth_m`, `length_m`, `attached` | Computed from the footprint and its neighbours by [building_form.py](../harness/building_form.py). `attached` is true when the footprint shares a wall of at least 2 m with a neighbour, whatever its form, and false otherwise; write it as a list, `"attached": [true]` or `"attached": [false]`. |

The forms carry no regional meaning. `detached` is a small building touching no neighbour. `row` is a small building sharing a wall. `perimeter` shares walls with a larger neighbour or encloses a court (an interior ring), so it is part of a closed block edge. A `slab` is at most 16 m deep, at least three times as long as deep and fills 70 % of its rectangle. A freestanding slab is a `slab`, and so is a slab that touches its neighbours only at its short ends (a chain of slabs end to end): the shape decides, as long as the shared wall is no more than 2.5 times its depth (two end walls). A slab that shares a long side stays `perimeter`. A freestanding building is otherwise a `point` (as wide as long and 25 m or taller), a `big-box` (1,500 m2 or more and at most 12 m high) or else a `block`. A very large, low building that shares walls is also a `big-box`. The thresholds have named defaults and can be changed under `forms`, for example `{"forms": {"slab_max_depth_m": 18, "slab_end_contact_max_ratio": 2}}`.

A short fictional profile for a town called Lindenmere shows the keys. Every key is optional.

```json
{
  "default_context": "mixed",
  "zones": [
    {"context": "estate", "polygon": [[0.0008, 0.0008], [0.0012, 0.0008], [0.0012, 0.0012], [0.0008, 0.0012]]},
    {
      "context": "market", "bbox": [-0.0006, -0.0004, 0.0, 0.0004],
      "note": "Hand-drawn around the market hall and its stalls", "source": "Field notes, 2026-12-01"
    }
  ],
  "disable_rules": ["timber-small"],
  "eras": [{"id": "early", "to": 1939}, {"id": "recent", "from": 1990}],
  "forms": {"slab_max_depth_m": 18},
  "variants": {
    "early-terrace": {
      "family": "plaster", "label": "Early terrace house", "roof": "gabled",
      "palette": ["#d4c3a3", "#c9b79a"], "reference": "Survey photographs, 2026-12-01"
    }
  },
  "rules": [
    {
      "id": "early-terrace",
      "when": {"form": ["row"], "era": ["early"], "height_m": [null, 12]},
      "variant": "early-terrace",
      "evidence": "Estimated",
      "reference": "Street survey of the old quarter"
    },
    {
      "id": "corner-shop", "when": {"use": ["retail"], "area_m2": {"lt": 120}}, "family": "shopfront",
      "evidence": "Derived", "after": "wall-brick", "note": "Placed after the mapped walls, so a mapped wall wins."
    }
  ],
  "areas": {
    "lindenmere": {"default": "mixed", "zones": [{"context": "timber", "bbox": [0.001, -0.001, 0.0015, 0.0]}], "rules": []}
  }
}
```

In `when`, a list means membership (`kind`, `use`, `context`, `form`, `era`, `wall`, `height_status`, and `attached` with `true` or `false`) and a pair means an inclusive range with `null` for an open end (`height_m`, `area_m2`, `floors`, `year`, `depth_m`, `length_m`). A range can also be an object with `gt`, `gte`, `lt` and `lte` when an edge must be exclusive. A `not_` prefix (`not_kind`) matches when the fact is missing or not in the list. All keys must hold. Each rule needs an `id`, an `evidence` and exactly one of `family` or `variant`. It can add a `roof` (a mapped roof shape still wins) and a `reference`. A variant gives a family, a label, a default roof and a palette. The wall colour is chosen from the palette by the building's id, so it is the same on every build, and a mapped colour still wins in the game. Zones are `bbox` ([west, south, east, north]) or `polygon` (longitude, latitude pairs). An area's own zones come first, then the city's `zones`, then the default. A zone and a rule can each carry a text `note`, and a zone a text `source`, for the reader of the file; the engine ignores them. A rule's `reference` is text as well. `"builtin_rules": false` drops the built-in set, so end your rules with one that has no `when`.

**Override a built-in rule.** City rules are tried before the built-in ones, so a city rule that replaces a built-in rule would otherwise need guards (`not_kind`, `not_wall`) to keep what the built-in rules before it decide. Two keys avoid the guards.

- `"disable_rules": ["<built-in id>", ...]` drops the named built-in rules (under an area, `areas.<id>.disable_rules`, only for that area). A city rule may reuse the id of a rule dropped for the whole city. An id that is not a built-in rule stops the build, and so does a profile that no longer has a rule without conditions to fall back on.
- `"after": "<built-in id>"` on a city or area rule places it right after that built-in rule instead of before all of them, so the built-in rules in front of it still decide first. `"after": "wall-brick"` (the last of the mapped-wall rules) keeps the canopy and service kinds and every mapped wall ahead of the rule. A dropped rule keeps its place for `after`. Rules placed at the same rule stay in order, an area's before the city's. An unknown id stops the build.

The built-in small-shop rules decide a retail or supermarket footprint under 400 m2. `shop-small` takes one under 9 m. `shop-small-unmeasured` also takes one under 13 m whose `height_status` is `Estimated` or `Synthetic`, because a height guessed from storeys or footprint size must not turn a small shop into a hall. A measured height of 9 m or more (status `Observed` or `Derived`) keeps the hall.

Unknown keys, families, variants, forms, eras, height statuses, contexts that no zone or default assigns, unknown `disable_rules` or `after` ids and duplicate ids stop the build with an error that names the rule. The file and `fabric_rules.json` are cache dependencies, so editing either rebuilds the `architecture` stage. The `buildings` stage notes `year_built` and `year_source`. A host context without a `bbox` (a test, say) measures the forms at the latitude of the middle of the buildings' own extent. A scene built from a synthetic source reports every observed and estimated value as synthetic, evidence included.

Check the result with the counts that the build stores next to `fabric_families` (`metrics.buildings.fabric_rules` and `fabric_evidence`) or with the review command.

```sh
./city fabric-review generated/my-district/scene.json
./city fabric-review generated/my-district/scene.json --strict
```

It prints the buildings per rule, evidence, family, context and form, then lists every building a fallback decided, with its type, use, height, area, context and form. A district atlas works too. `--strict` exits with 1 while any building remains. A city without its own rules reaches the fallback often (every building no built-in rule recognises), so expect a long list and a failing `--strict` until you have written rules for its patterns; use it as a gate only once they exist. Write a rule for each pattern you recognised in the field notes, or record why the fallback stands. The city massing level applies the same rules to buildings outside the detailed scenes. It takes its zones from the massing file, so only `rules`, `variants`, `eras` and `forms` of the fabric file apply there. A variant's palette colour reaches the far city too (a mapped wall colour still wins, and a palette colour outside the far city's lightness and saturation bounds is held to them, as a mapped one is). A city that is already joined can adopt changed rules without rebuilding its districts with the [`fabric` pass of `./city refine`](REFINE.md).

### Choose the builders for your place

The agent can select modules by adding files to the area profile. The filenames below are profile **keys**. Each value points to a local catalogue you prepare from the study. Start with one site, check its ID and evidence, then reuse the treatment where the same design occurs.

| What the user recognises | Builder and profile key | Evidence to collect |
| --- | --- | --- |
| Roofs and walls across an ordinary block | [Building fabric](../harness/building_fabric.py) runs by default. Optional `building_fabric_file` adds [rules](#ordinary-buildings) for local types, ages and forms | Compare roof shape, ridge direction, materials, building types, ages and block forms for a representative sample. |
| A tower, dome or civic building | [Architecture](../harness/architecture.py) · `architecture_file` | Start with the [example tower](../examples/harbor/architecture.json). Record dimensions, target ID and the view used to check it. |
| A distinctive row of shops | [Streetscape](../harness/streetscape.py) · `streetscapes_file` | Identify the street-facing wall, frontage rhythm, entrances and upper floors. |
| Schools and campuses | [Education](../harness/education.py) · `education_file` | Match representative exteriors to footprints and retain wings and courtyards. |
| A fuel station | [Fuel stations](../harness/fuel_stations.py) · `fuel_stations_file` | Supply a network profile and its inventory with orientation, canopy dimensions and brand cues. |
| A fountain | [Fountains](../harness/fountains.py) · `fountains_file` | Supply mapped geometry, dated references and a review view. Inspect the `fountains` layer in the version 1 scene. |

These are advanced inputs. Follow the linked loaders for their structures. Keep one architectural treatment per target. Check the version 1 output, then confirm that the selected viewer and transport format support the detail you added. Tile verification covers the collections listed in [the format guide](SCENES.md).

### Time and transport

The optional `clock` object takes an ISO `date` and an IANA `timeZone`. The centre of the district provides the default solar coordinates. The `traffic` option builds a directed lane network and turn movements from mapped roads. It does not predict actual congestion.

For scheduled service, add this object to the area. Use a GTFS ZIP with the text files at its root. Set a service day included in the feed and provide its source and terms.

```json
{
  "transit": {
    "file": "timetable.zip",
    "date": "2026-06-22",
    "url": "https://example.org/transit",
    "terms": "Replace with the publisher's terms"
  }
}
```

Use feeds with routes, trips, stops, explicit arrival and departure times, and calendar or calendar exceptions. Shapes are optional. Without a usable shape, the exported call stays unmatched. The schedule covers the supplied feed for the service date. Use a local subset when the feed is large.

## Check open water

The `water` stage follows terrain corrections. It uses mapped surfaces and channels. Add [water checks and a seasonal service](WATER.md) for a waterfront. Use `./city water harbor-tiles --expect-surface harbour` to check the packaged geometry. Ornamental fountains have their own builder.

## Check a building height

How tall is the school in the second example? After [setup](../README.md#build-your-first-district), run these commands from the repository root.

```sh
./city build orchard
.venv/bin/python - <<'PY'
import json
from pathlib import Path

scene = json.loads(Path("generated/orchard/scene.json").read_text())
for building in scene["buildings"]["features"]:
    p = building["properties"]
    print(p["name"] or building["id"], f'{p["height_m"]:.1f} m', p["height_method"])
PY
```

Three storeys at 3.2 metres each give **9.6 metres**. [Orchard Grove](../examples/orchard/area.json) is synthetic. With real map data, that calculation is marked as an estimate.

## Optional Python helpers

The commands above use only the packages in `requirements.txt`. The lower-level `municipal_water` and `margin_streets` helpers read prepared PBF extracts and additionally need `osmium`. Install it with `.venv/bin/python -m pip install osmium` if you call these helpers directly.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Stage registry needs a newer Python | Create the virtual environment with Python 3.12 or newer. |
| Missing node or relation | Export the area again with complete references. |
| Empty map | Check coordinate order, the extract extent and the presence of building or highway tags. |
| Unknown recipe or missing target | Build once without the catalogue and check the IDs in the scene. |
| Checksum mismatch | Rebuild from the original inputs into a clean output directory. |
| `Warning: build --tiles did not read the profile key …` | No builder in a `--tiles` build looked that key up. Check its spelling against the suggested name, whether its builder belongs to a newer version, or whether another command (export, refine, facts, package) reads it. Shorter builds skip this check. |
